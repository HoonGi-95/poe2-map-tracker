"""캡처에 찍힌 경로석·서판·주얼을 보상과 모름 칸에서 빼기(사용자 결정 2026-12-22, 23). 그림은 코드로 그린 가짜이고, 받기는 이 PC 안의
시험 서버(127.0.0.1)로만 한다. 데이터 폴더는 임시 폴더다."""
import contextlib
import http.client
import http.server
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
from contextlib import redirect_stdout
from unittest import mock

import tracker.__main__ as M
from tracker import analysis, datastate, gamedata, inventory, menu, paths, report, vision
from tracker.png import encode_png

from made_glyphs import MADE
from test_edits import EditBase
from test_rewards import cell
from test_vision import CELL, GRID, ICONS, disc, halves, matcher, screen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
    CONFIG = json.load(f)
RULES = CONFIG["exclude_items"]


def row(ref, ko, icon=None, **more):
    return dict({"refName": ref, "name": ko, "namespace": "ITEM", "icon": icon or f"http://x/{ref}.png"}, **more)


class Classify(unittest.TestCase):
    def kinds(self, rows, rules=RULES):
        return {r["refName"]: kind for kind, r in gamedata.excluded_rows(rows, rules)}

    def test_category_base_and_name(self):
        rows = [
            row("Waystone (Tier 1)", "경로석(1등급)", craftable={"category": "Map"}),
            row("Breach Tablet", "균열 서판", craftable={"category": "TowerAugment"}),
            row("Some Unique", "어떤 고유", namespace="UNIQUE", unique={"base": "Breach Tablet"}),   # 베이스로
            row("Odd Tablet", "이상한 것", namespace="UNIQUE"),                                     # 이름으로
            row("Other Unique", "다른 서판", namespace="UNIQUE"),
            row("Unique Ring", "고유 반지", namespace="UNIQUE", unique={"base": "Gold Ring"}),
            row("Tableting Orb", "오브", namespace="UNIQUE"),
            row("Stone Tablet", "돌 서판", craftable={"category": "Currency"}),                    # 고유가 아니면 이름으로 빼지 않는다
            row("Chaos Orb", "카오스 오브"),
            row("Ruby", "루비", craftable={"category": "Jewel"}),
            row("Unique Jewel", "고유 주얼", namespace="UNIQUE", unique={"base": "Ruby"}),
            row("Jeweller's Orb", "쥬얼러 오브", craftable={"category": "Currency"}),
            row("Gold Ring", "금반지", craftable={"category": "Ring"}),                             # 주얼 말고는 빼지 않는다
        ]
        self.assertEqual(self.kinds(rows), {"Waystone (Tier 1)": "waystone", "Breach Tablet": "tablet",
                                            "Some Unique": "tablet", "Odd Tablet": "tablet", "Other Unique": "tablet",
                                            "Ruby": "jewel", "Unique Jewel": "jewel"})

    def test_no_rules_or_empty_rule_excludes_nothing(self):
        rows = [row("Chaos Orb", "카오스 오브")]
        self.assertEqual(self.kinds(rows, None), {})
        self.assertEqual(self.kinds(rows, [{"kind": "tablet"}]), {})


class Server:
    """이름표·시세 항목·아이콘을 주는 이 PC 안의 시험 서버. 받은 요청(주소, UA)을 적는다."""

    def __init__(self, case, icons, rows, listed):
        self.calls, self.codes = [], {}
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                outer.calls.append((self.path, self.headers["User-Agent"]))
                code = outer.codes.get(self.path, 200)
                body = outer.pages.get(self.path)
                self.send_response(code if body is not None else 404)
                self.end_headers()
                if code == 200 and body is not None:
                    self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.http = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.http.server_port}"
        self.pages = {f"/i/{n}.png": encode_png(*ICONLIKE[i]) for n, i in icons.items()}
        self.pages["/names"] = "\n".join(json.dumps(r).replace('"/i/', f'"{self.base}/i/') for r in rows).encode()
        self.pages["/p/Currency"] = json.dumps({"items": [{"id": i, "name": n} for i, n in listed.items()]}).encode()
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        case.addCleanup(self.http.server_close)
        case.addCleanup(self.http.shutdown)
        self.cfg = dict(CONFIG, user_agent="시험".encode().hex(), request_delay_seconds=0, price_list_delay_seconds=0,
                        name_table_url=self.base + "/names", price_list_url=self.base + "/p/{type}",
                        price_categories=["Currency"], inventory_grid={"pitch": CELL})

    def paths(self):
        out = [p for p, _ in self.calls]
        self.calls.clear()
        return out


# 가짜 아이콘. way1·way2는 거의 같은 경로석(등급만 다름)
ICONLIKE = {"red": disc((200, 40, 40)), "green": disc((40, 190, 60)), "way1": halves((220, 200, 60), (60, 80, 220)),
            "way2": halves((220, 200, 60), (60, 80, 216)), "tab": halves((60, 160, 120), (150, 60, 160))}
ROWS = [row("Red Orb", "빨간 오브", "/i/red.png"), row("Green Orb", "초록 오브", "/i/green.png"),
        row("Waystone (Tier 1)", "경로석(1등급)", "/i/way1.png", craftable={"category": "Map"}),
        row("Waystone (Tier 2)", "경로석(2등급)", "/i/way2.png", craftable={"category": "Map"}),
        row("Breach Tablet", "균열 서판", "/i/tab.png", craftable={"category": "TowerAugment"}),
        row("Shared Tablet", "같은 그림 서판", "/i/red.png", craftable={"category": "TowerAugment"}),
        row("Lost Tablet", "주소 없는 서판", "%NOT_FOUND%", craftable={"category": "TowerAugment"})]


def serve(case):
    return Server(case, {n: n for n in ICONLIKE}, ROWS, {"red": "Red Orb", "green": "Green Orb"})


class Fetch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.server = serve(self)
        self.data = gamedata.GameData(self.root)

    def update(self, **kw):
        self.data.update(self.server.cfg, log=lambda *_: None, **kw)

    def test_icons_are_fetched_once_like_the_others(self):
        self.update()
        agents = {ua for _, ua in self.server.calls}
        self.assertEqual(agents, {self.server.cfg["user_agent"]})
        self.assertEqual(sorted(self.server.paths()),
                         sorted(["/names", "/p/Currency"] + [f"/i/{n}.png" for n in ICONLIKE]))
        self.assertEqual({i["en"] for i in self.data.items()}, {"Red Orb", "Green Orb"})    # 고르는 목록에는 없다
        self.assertEqual({v["en"]: v["kind"] for v in self.data.excluded().values()},       # 시세 항목과 같은 그림은 빠진다
                         {"Waystone (Tier 1)": "waystone", "Waystone (Tier 2)": "waystone", "Breach Tablet": "tablet"})
        self.assertEqual(len(self.data.signatures(CELL)), 5)
        self.update()
        self.assertEqual(self.server.paths(), ["/names"])       # 이미 있는 것은 다시 받지 않는다

    def test_404_is_remembered_and_429_stops(self):
        self.server.codes["/i/tab.png"] = 404
        self.update()
        self.assertEqual(list(datastate.read_icon_failures(self.root)), [self.server.base + "/i/tab.png"])
        self.assertEqual(len(self.data.signatures(CELL)), 4)
        self.server.paths()
        self.update(retry_failed_icons=False)                   # 자동 받기는 다시 요청하지 않는다
        self.assertNotIn("/i/tab.png", self.server.paths())
        self.server.codes["/i/tab.png"] = 429
        with self.assertRaises(urllib.error.HTTPError):
            self.update()

    def test_without_rules_nothing_more_is_fetched(self):
        self.server.cfg.pop("exclude_items")
        self.update()
        self.assertEqual(sorted(self.server.paths()), ["/i/green.png", "/i/red.png", "/names", "/p/Currency"])
        self.assertEqual(self.data.excluded(), {})

    def test_old_data_without_the_file_works(self):
        self.update()
        os.remove(self.data.excluded_path)
        self.assertEqual(self.data.excluded(), {})


class AutoFetch(unittest.TestCase):
    """이 기능 전에 데이터를 받아 둔 PC(뺄 아이콘만 없음)의 자동 받기(사용자 결정 2026-12-22).
    한 번 받으면, 또는 한 번 실패하면 켤 때마다 다시 나가지 않는다. launch가 watch를 한 번 켠 것과 같은 판단을 한다."""
    ICONS = ["/i/tab.png", "/i/way1.png", "/i/way2.png"]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {paths.ENV: tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.root, self.block = paths.path("gamedata"), paths.path("update_block")
        self.server = serve(self)
        self.cfg = self.server.cfg
        old = dict(self.cfg)
        old.pop("exclude_items")
        self.data = gamedata.GameData(self.root)
        self.data.update(old, log=lambda *_: None)
        os.remove(self.data.excluded_path)
        self.server.paths()

    def launch(self, manual=False, now=1e9):
        """(판단, 나간 요청들). auto_update(__main__)와 같은 순서로 판단하고, 받기로 하면 update-data를 돌린다."""
        reason = datastate.missing(self.root, self.cfg)
        block = datastate.blocked(datastate.read_block(self.block), self.cfg, manual, now)
        plan = menu.auto_update_plan(reason, True, False, block)
        if plan == "start":
            with redirect_stdout(io.StringIO()):
                try:
                    M.update_data(self.cfg, now=lambda: now, auto=not manual)
                except SystemExit:
                    plan = "failed"
        return plan, self.server.paths()

    def test_fetched_once_with_only_the_new_icons(self):
        self.assertEqual(datastate.missing(self.root, self.cfg), datastate.NO_EXCLUDED)
        plan, sent = self.launch()
        self.assertEqual((plan, sent[0], sorted(sent[1:])), ("start", "/names", self.ICONS))
        self.assertEqual(len(self.data.excluded()), 3)
        self.assertEqual(len(self.data.signatures(CELL)), 5)
        self.assertEqual(self.launch(), (None, []))
        self.assertEqual(self.launch(manual=True), (None, []))

    def test_no_rules_is_not_a_reason(self):
        self.cfg["exclude_items"] = []
        self.assertEqual(self.launch(), (None, []))

    def test_name_table_without_such_items_does_not_ask_again(self):
        self.server.pages["/names"] = b"\n".join(self.server.pages["/names"].splitlines()[:2])
        self.assertEqual(self.launch(), ("start", ["/names"]))
        self.assertEqual(self.data.excluded(), {})
        self.assertEqual(self.launch(), (None, []))

    def test_refused_icons_do_not_ask_again(self):
        self.server.codes.update((p, 404) for p in self.ICONS)
        self.assertEqual(self.launch()[0], "start")
        self.assertEqual(self.launch(), (None, []))

    def test_429_stops_until_the_user_asks(self):
        self.server.codes["/i/way1.png"] = 429
        self.assertEqual(self.launch()[0], "failed")
        self.assertEqual(self.launch(), ("blocked", []))
        self.server.codes.clear()
        self.assertEqual(self.launch(manual=True)[0], "start")
        self.assertEqual(self.launch(), (None, []))

    def test_server_error_or_no_network_is_not_retried_at_every_launch(self):
        url = self.cfg["name_table_url"]
        for case in ("5xx", "network", "cut"):
            with self.subTest(case):
                if case == "5xx":
                    self.server.codes["/names"] = 503
                elif case == "network":
                    self.cfg["name_table_url"] = "http://127.0.0.1:1/names"
                with mock.patch.object(gamedata, "_get", side_effect=http.client.IncompleteRead(b"")) if case == "cut" \
                        else contextlib.nullcontext():
                    self.assertEqual(self.launch(manual=True)[0], "failed")
                self.assertEqual(self.launch(), ("blocked", []))
                rec = datastate.read_block(self.block)
                self.assertIn("[설정]을 열었다 닫으면", datastate.blocked(rec, self.cfg, False, 1e9))
                self.server.codes.clear()
                self.cfg["name_table_url"] = url
        self.assertEqual(self.launch(manual=True)[0], "start")         # [설정]을 닫음: 다시 받고 기록을 지운다
        self.assertIsNone(datastate.read_block(self.block))
        self.assertEqual(self.launch(), (None, []))

    def test_missing_data_keeps_the_old_rule_for_network_errors(self):
        os.remove(self.data.items_path)
        self.server.codes["/names"] = 503
        self.assertEqual(self.launch()[0], "failed")
        self.assertEqual(self.launch()[0], "failed")                    # 데이터가 없으면 전처럼 켤 때 다시 받는다

    def test_cut_off_before_the_signatures_is_not_done(self):
        with mock.patch.object(gamedata.GameData, "build_signatures", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.launch()
        self.server.paths()
        self.assertEqual(self.launch(), ("start", ["/names"]))          # 받은 아이콘은 다시 받지 않는다
        self.assertEqual(len(self.data.signatures(CELL)), 5)


class NewKind(AutoFetch):
    """경로석·서판 아이콘까지 받아 둔 PC에 종류(주얼)가 늘어난 경우: 한 번 더, 새 아이콘만 받는다(사용자 결정 2026-12-23).
    AutoFetch의 시험(한 번 받거나 실패하면 켤 때마다 다시 나가지 않음)도 이 상태에서 그대로 돈다."""
    ICONS = ["/i/jewel.png"]

    def setUp(self):
        super().setUp()
        self.data.update(dict(self.cfg, exclude_items=[r for r in RULES if r["kind"] != "jewel"]), log=lambda *_: None)
        os.remove(os.path.join(self.root, datastate.EXCLUDED_KINDS))        # 앞 버전은 이 파일을 쓰지 않았다
        self.server.pages["/i/jewel.png"] = encode_png(*halves((90, 40, 160), (230, 150, 40)))
        self.server.pages["/names"] += b"\n" + json.dumps(
            row("Ruby", "루비", self.server.base + "/i/jewel.png", craftable={"category": "Jewel"})).encode()
        self.server.paths()

    def test_fetched_once_with_only_the_new_icons(self):
        self.assertEqual(datastate.excluded_kinds(self.root), {"waystone", "tablet"})
        self.assertEqual(self.launch(), ("start", ["/names", "/i/jewel.png"]))
        self.assertEqual(datastate.excluded_kinds(self.root), {"waystone", "tablet", "jewel"})
        self.assertEqual(self.data.excluded_kinds(), {"waystone", "tablet", "jewel"})
        self.assertEqual(self.launch(), (None, []))

    def test_name_table_without_such_items_does_not_ask_again(self):
        self.server.pages["/names"] = b"\n".join(self.server.pages["/names"].splitlines()[:-1])
        self.assertEqual(self.launch(), ("start", ["/names"]))
        self.assertEqual(self.data.excluded_kinds(), {"waystone", "tablet"})
        self.assertEqual(self.launch(), (None, []))

    def test_429_stops_until_the_user_asks(self):
        self.server.codes["/i/jewel.png"] = 429
        self.assertEqual(self.launch()[0], "failed")
        self.assertEqual(self.launch(), ("blocked", []))

    def test_cut_off_before_the_signatures_is_not_done(self):
        with mock.patch.object(gamedata.GameData, "build_signatures", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.launch()
        self.server.paths()
        self.assertEqual(self.launch(), ("start", ["/names"]))
        self.assertEqual(self.launch(), (None, []))


class Match(unittest.TestCase):
    """split·split2는 거의 같은 아이콘(닮은 경로석 둘)."""

    def find(self, name, names, excluded=()):
        return vision.scan(screen({(0, 0): name}), GRID, matcher(names=names, excluded=excluded))[0][2]

    def test_alike_excluded_icons_do_not_make_it_unknown(self):
        names = ("red", "split", "split2")
        self.assertIsNone(self.find("split", names).key)
        self.assertIn(self.find("split", names, ("split", "split2")).key, ("split", "split2"))

    def test_close_to_a_price_item_is_unknown(self):
        for excluded in (("split",), ("split2",)):
            for shown in ("split", "split2"):
                with self.subTest(excluded=excluded, shown=shown):
                    self.assertIsNone(self.find(shown, ("red", "split", "split2"), excluded).key)

    def test_many_excluded_icons_do_not_hide_the_rival(self):
        """닮은 경로석이 자리 찾기·세밀한 비교의 후보 자리를 모두 채워도, 닮은 시세 항목과 재 보고 모름으로 둔다."""
        alike = {f"w{i}": halves((220, 200, 60), (60, 80, 220 - i % 3)) for i in range(16)}
        with mock.patch.dict(ICONS, alike):
            names = ("red", "green", "split", *alike)
            self.assertIsNone(self.find("w0", names, tuple(alike)).key)
            self.assertIn(self.find("w0", ("red", "green", *alike), tuple(alike)).key, alike)
            self.assertEqual(self.find("red", names, tuple(alike)).key, "red")

    def test_price_item_reading_is_the_same_with_excluded_icons(self):
        cells = {(0, 0): "red", (0, 2): "green", (1, 1): "split3", (1, 3): "shard"}
        names = ("red", "green", "split3", "shard")
        plain = vision.scan(screen(cells), GRID, matcher(names=names))
        more = vision.scan(screen(cells), GRID, matcher(names=(*names, "split"), excluded=("split",)))
        self.assertEqual([(r, c, m.key, m.shift) for r, c, m in plain], [(r, c, m.key, m.shift) for r, c, m in more])

    def test_only_and_shifts_read_the_same_as_the_whole_screen(self):
        cells = {(0, 0): "red", (0, 2): "green", (1, 1): "split"}
        px = screen(cells, at=3, pad=4)
        m = matcher(names=("red", "green", "split"), excluded=("split",))
        whole = {(r, c): v for r, c, v in vision.scan(px, GRID, m)}
        part = vision.scan(px, GRID, m, 0, {(1, 1): 7}, [whole[0, 0].shift, whole[0, 2].shift])
        self.assertEqual([(r, c, v.key, v.shift) for r, c, v in part], [(1, 1, "split", whole[1, 1].shift)])


class Records(EditBase):
    """저장과 응답."""

    def cap(self):
        return self.store.db.execute("SELECT id FROM captures WHERE run_id=?", (self.run1,)).fetchone()[0]

    def excluded(self):
        return self.store.db.execute("SELECT excluded, unknown FROM captures WHERE id=?", (self.cap(),)).fetchone()

    def test_responses_and_text(self):
        self.store.save_rewards(self.cap(), [cell(0, 0, "chaos", 3), cell(0, 1)], "t", [[1, 0, "waystone"], [1, 1, "tablet"]])
        res = self.build()
        run = res["run"][str(self.run1)]
        self.assertEqual((run["run"]["excluded_cells"], run["run"]["unknown_cells"]), (2, 1))
        self.assertEqual(run["excluded"], [{"capture_id": self.cap(), "row": 1, "col": 0, "kind": "waystone", "rows": 1, "cols": 1},
                                           {"capture_id": self.cap(), "row": 1, "col": 1, "kind": "tablet", "rows": 1, "cols": 1}])
        self.assertEqual(res["batch"]["1"]["batch"]["excluded_cells"], 2)
        self.assertEqual(res["batch"]["2"]["batch"]["excluded_cells"], 0)       # 분석 전(NULL)은 0
        self.assertIn("뺀 것 2: 경로석 1 · 서판 1", report.text(report.collect(self.store.db, self.basis), self.basis))

    def test_hand_edited_cells_win_on_reanalysis(self):
        cid = self.cap()
        self.store.save_rewards(cid, [cell(0, 0), cell(0, 1), cell(1, 0), cell(1, 1)], "t")
        ids = [i for (i,) in self.store.db.execute("SELECT id FROM rewards WHERE capture_id=? ORDER BY id", (cid,))]
        self.ed.reward_item(ids[0], "Currency", "chaos", 2)                     # 정하기
        self.ed.reward_delete(ids[1])                                           # 보상 아님
        self.ed.undo(self.ed.rewards_delete([ids[2]])["edit"])                  # 보상 아님을 되돌림
        self.assertEqual(set(self.store.unjudged()[0]["cells"].values()), {ids[3]})     # 다시 볼 칸은 손대지 않은 칸뿐
        every = [[r, c, "waystone"] for r in (0, 1) for c in (0, 1)]
        self.store.save_rewards(cid, [], "t2", every)                           # --reanalyze: 네 칸 모두 경로석으로 봄
        self.assertEqual(self.excluded(), (json.dumps([[1, 1, "waystone"]]), 1))
        self.assertEqual([i for (i,) in self.store.db.execute(
            "SELECT id FROM rewards WHERE capture_id=? ORDER BY id", (cid,))], [ids[0], ids[2]])

    def test_recheck_result_is_dropped_if_the_capture_changed(self):
        cid = self.cap()
        self.store.save_rewards(cid, [cell(0, 0), cell(0, 1)], "t")
        t = self.store.unjudged()[0]
        self.assertEqual(self.store.save_excluded(cid, "다른 시각", {t["cells"][0, 0]: [0, 0, "tablet"]}), 0)
        self.assertEqual(self.excluded(), (None, 2))
        self.ed.reward_item(t["cells"][0, 1], "Currency", "chaos", 1)           # 그 사이 고친 줄
        found = {wid: [*at, "tablet"] for at, wid in t["cells"].items()}
        self.assertEqual(self.store.save_excluded(cid, t["taken_at"], found), 1)
        self.assertEqual(self.excluded(), (json.dumps([[0, 0, "tablet"]]), 0))

    def test_new_shot_on_the_same_return_forgets_the_excluded_cells(self):
        cid = self.cap()
        self.store.save_rewards(cid, [], "t", [[0, 0, "tablet"]])
        self.store.save_capture(self.run1, "x", cid, "2026-12-09 20:31:00", "a.png", {"pitch": 53}, 1)
        self.assertEqual(self.excluded(), (None, None))


class OldCaptures(EditBase):
    """아이콘을 받기 전에 분석한 캡처: 모름으로 남아 있다가, 받은 뒤 다음 stats에서 한 번 다시 보고 빠진다."""

    def setUp(self):
        super().setUp()
        self.server = serve(self)
        self.server.cfg["marks_path"] = os.path.join(self.tmp, "marks-53px.json")     # 저장소의 기준 모양 없이도 돌게
        with open(self.server.cfg["marks_path"], "w", encoding="utf-8") as f:
            json.dump(MADE.profile, f)
        self.root = os.path.join(self.tmp, "gamedata")
        self.data = gamedata.GameData(self.root)
        patch = mock.patch("tracker.paths.path", lambda name: os.path.join(self.tmp, name))
        patch.start()
        self.addCleanup(patch.stop)
        cid, image = self.store.db.execute("SELECT id, image FROM captures WHERE run_id=?", (self.run1,)).fetchone()
        self.cid = cid
        with mock.patch.dict(ICONS, {**ICONLIKE, "other": disc((90, 90, 220))}):
            px = screen({(0, 0): "red", (0, 1): "way1", (1, 0): "tab", (1, 1): "other"}, cols=2, rows=2)
        self.image = os.path.join(self.world.image_dir, image)
        with open(self.image, "wb") as f:
            f.write(encode_png(len(px[0]) // 4, len(px), px))
        self.store.db.execute("UPDATE captures SET analyzed_at=NULL, grid=? WHERE id=?", (json.dumps(
            {"x": 0, "y": 0, "pitch": CELL, "cols": 2, "rows": 2}), cid))
        self.store.db.execute("DELETE FROM rewards")

    def fetch(self, rules=True):
        self.data.update(self.server.cfg if rules else dict(self.server.cfg, exclude_items=[]), log=lambda *_: None)
        if not rules:
            os.remove(self.data.excluded_path)      # 이 기능 전의 데이터에는 이 파일이 없다

    def read(self):
        todo = [c for c in self.store.captures() if c[0] == self.cid]
        analysis.analyze(self.store, todo, self.world.image_dir,
                         lambda g: inventory.load_recognizer(self.server.cfg, ROOT, g), "t", lambda *_: None)

    def recheck(self):
        return analysis.recheck(self.store, self.world.image_dir,
                                lambda g: inventory.load_matcher(self.server.cfg, g), lambda *_: None)

    def state(self):
        rows = self.store.db.execute("SELECT row, col, item_id FROM rewards WHERE capture_id=? ORDER BY row, col",
                                     (self.cid,)).fetchall()
        excluded, unknown = self.store.db.execute("SELECT excluded, unknown FROM captures WHERE id=?",
                                                  (self.cid,)).fetchone()
        return rows, excluded and json.loads(excluded), unknown

    AFTER = ([(0, 0, "red"), (1, 1, None)], [[0, 1, "waystone"], [1, 0, "tablet"]], 1)

    def test_new_capture_leaves_them_out(self):
        self.fetch()
        self.read()
        self.assertEqual(self.state(), self.AFTER)

    def test_unknown_until_icons_arrive_then_rechecked_once(self):
        self.fetch(rules=False)
        self.read()
        before = ([(0, 0, "red"), (0, 1, None), (1, 0, None), (1, 1, None)], None, 3)
        self.assertEqual(self.state(), before)          # 지금까지와 같다
        self.recheck()                                  # 뺄 아이콘이 없으면 가려 본 것으로 치지 않는다
        self.assertEqual(self.state(), before)
        self.fetch()
        self.assertEqual(self.recheck(), (1, 2))
        self.assertEqual(self.state(), self.AFTER)      # 처음부터 분석한 것과 같다
        os.remove(self.image)
        self.assertEqual(self.recheck(), (0, 0))        # 한 번만

    def test_kind_added_later_is_looked_at_once_more(self):
        """경로석·서판만 가려 본 캡처(앞 버전)에서 나중에 받은 주얼만 더 빠진다."""
        self.fetch()
        self.read()
        self.store.db.execute("UPDATE captures SET judged=NULL WHERE id=?", (self.cid,))
        self.server.pages["/i/other.png"] = encode_png(*disc((90, 90, 220)))
        self.server.pages["/names"] += b"\n" + json.dumps(
            row("Ruby", "루비", self.server.base + "/i/other.png", craftable={"category": "Jewel"})).encode()
        self.fetch()
        kinds = self.data.excluded_kinds()
        look = lambda: analysis.recheck(self.store, self.world.image_dir, lambda g: inventory.load_matcher(self.server.cfg, g),
                                        lambda *_: None, kinds)
        self.assertEqual(look(), (1, 1))
        self.assertEqual(self.state(), ([(0, 0, "red")], [*self.AFTER[1], [1, 1, "jewel"]], 0))
        self.assertEqual(look(), (0, 0))

    def test_unreadable_image_is_left_for_later(self):
        self.fetch(rules=False)
        self.read()
        self.fetch()
        with open(self.image, "rb") as f:
            data = f.read()
        with open(self.image, "wb") as f:
            f.write(data[:100])
        self.assertEqual(self.recheck(), (0, 0))
        self.assertIsNone(self.state()[1])
        with open(self.image, "wb") as f:
            f.write(data)
        self.assertEqual(self.recheck(), (1, 2))


if __name__ == "__main__":
    unittest.main()
