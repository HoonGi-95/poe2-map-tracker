"""'모름' 칸 몰아서 보기(tracker/unknown_cells.py)와 여러 칸을 한 번에 고치기(edits.Editor의 rewards.*).
사용자의 데이터 폴더가 아니라 메모리 DB, 임시 폴더, 코드로 그린 가짜 캡처 이미지로 시험한다."""
import json
import os
import random

from tracker import report, unknown_cells, webdata
from tracker.edits import MAX_BULK, EditError
from tracker.png import encode_png

from test_edits import EditBase
from test_editserver import ServerBase
from test_rewards import analyze, cell

SIZE = 106          # FakeWorld의 캡처: 2x2칸, 칸 53px, 둘레 없음


def paint(path, cells, seed=0):
    """캡처 이미지를 다시 그린다. cells: {(행, 열): (r, g, b) 또는 (색, '무늬')}. 칸 안쪽에 그 색의 네모(아이콘 흉내),
    무늬가 'digit'이면 왼쪽 위(개수 숫자 자리)에 흰 획을 더한다. 바탕은 어두운 색에 작은 잡음."""
    rnd = random.Random(seed)
    px = [[(8 + rnd.randrange(4), 7 + rnd.randrange(4), 10 + rnd.randrange(4)) for _ in range(SIZE)] for _ in range(SIZE)]
    for (r, c), spec in cells.items():
        color, mark = (spec, None) if isinstance(spec[0], int) else spec
        for y in range(r * 53 + 8, r * 53 + 46):
            for x in range(c * 53 + 8, c * 53 + 46):
                # 아이콘 흉내: 가운데가 밝고 가장자리로 갈수록 어두운 색(칸마다 같은 모양)
                k = 1.0 - (abs(x - c * 53 - 27) + abs(y - r * 53 - 27)) / 60
                px[y][x] = tuple(max(0, min(255, int(v * k) + rnd.randrange(-2, 3))) for v in color)
        if mark == "digit":         # 개수 숫자 자리(왼쪽 위)
            for y in range(r * 53 + 2, r * 53 + 14):
                for x in range(c * 53 + 3, c * 53 + 9):
                    px[y][x] = (240, 240, 240)
        if mark == "tier":          # 등급 표시 자리(오른쪽 아래)
            for y in range(r * 53 + 36, r * 53 + 51):
                for x in range(c * 53 + 34, c * 53 + 51):
                    px[y][x] = (240, 240, 240)
    rows = [bytes(v for p in line for v in (*p, 255)) for line in px]
    with open(path, "wb") as f:
        f.write(encode_png(SIZE, SIZE, rows))


GOLD, BLUE, RED = (200, 160, 40), (40, 90, 210), (190, 40, 40)


class UnknownBase(EditBase):
    def setUp(self):
        super().setUp()
        self.slot = 0
        self.prepare()

    def prepare(self):
        """시험마다 기록을 더 만드는 자리(편집 서버 시험은 서버가 DB를 복사하기 전에 만든다)."""

    @staticmethod
    def at(minute, sec=0):
        """로그 날짜(2026-12-09)의 21:30부터 minute분 뒤. Base의 기록(21:20까지) 다음."""
        m = 21 * 60 + 30 + minute
        return f"{m // 60:02d}:{m % 60:02d}:{sec:02d}"

    def open_new(self):
        base = 10 * self.slot
        self.slot += 1
        if self.store.open_batch() is not None:             # Base의 열린 묶음 2를 닫는다
            self.world.toggle("2026-12-09 " + self.at(base))
        self.world.toggle("2026-12-09 " + self.at(base, 30))
        return base

    def play(self, base, i, picture, cells):
        """판 하나를 돌고 캡처한 뒤 그 캡처 이미지를 picture로 다시 그리고 cells를 분석 결과로 저장한다. 캡처 id."""
        self.game.run(self.at(base + 1 + 3 * i), self.at(base + 3 + 3 * i), "MapCrypt", 1000 * self.slot + i)
        self.world.now = "2026-12-09 " + self.at(base + 3 + 3 * i, 30)
        self.world.actions.capture()
        cid, image = self.store.db.execute("SELECT id, image FROM captures ORDER BY id DESC LIMIT 1").fetchone()
        paint(os.path.join(self.world.image_dir, image), picture, seed=cid)
        self.store.save_rewards(cid, cells, "2026-12-09 23:59:00")
        return cid

    def add_batch(self, runs):
        """닫힌 묶음 하나. runs: [( {(행, 열): 그림}, [보상 칸] )](판 2개까지). 묶음 id."""
        base = self.open_new()
        bid = self.store.open_batch()
        for i, (picture, cells) in enumerate(runs):
            self.play(base, i, picture, cells)
        self.world.toggle("2026-12-09 " + self.at(base + 9))
        return bid

    def unknown(self, league="Standard", memo=None, persist=False):
        b = self.builder()
        return unknown_cells.build(self.store.db, league, b.capture_view, self.world.image_dir, memo, persist)

    def ids(self, res):
        return [[c["id"] for c in g["cells"]] for g in res["groups"]]


class Grouping(UnknownBase):
    def test_same_looking_cells_are_grouped_across_runs_and_batches(self):
        one = self.add_batch([
            ({(0, 0): GOLD, (0, 1): BLUE}, [cell(0, 0), cell(0, 1)]),
            ({(1, 1): (GOLD, "digit"), (1, 0): RED}, [cell(1, 1, count=7), cell(1, 0)]),
        ])
        two = self.add_batch([({(0, 0): GOLD, (1, 1): BLUE}, [cell(0, 0, count=None), cell(1, 1)])])
        res = self.unknown()
        by_size = [(g["kind"], g["size"], g["batches"]) for g in res["groups"]]
        # 금색 3칸(묶음 2개에 걸침, 하나는 개수 숫자가 있어도), 파랑 2칸, 빨강 1칸, Base의 밝은 칸 1칸(1행 0열)
        self.assertEqual(by_size[:2], [("item", 3, 2), ("item", 2, 2)])
        self.assertEqual(sorted(s for _, s, _ in by_size), [1, 1, 2, 3])
        gold = res["groups"][0]
        self.assertEqual([(c["batch_id"], c["row"], c["col"]) for c in gold["cells"]],
                         [(one, 0, 0), (one, 1, 1), (two, 0, 0)])
        self.assertEqual(gold["cells"][0]["distance"], 0.0)                 # 대표
        self.assertTrue(all(c["distance"] <= unknown_cells.MAX_DISTANCE for c in gold["cells"]))
        self.assertEqual([c["run"] for c in gold["cells"]], [1, 2, 1])     # 묶음 안의 판 번호
        self.assertEqual(res["cells"], 7)
        self.assertEqual(res["locked"], 0)
        for g in res["groups"]:
            for c in g["cells"]:
                cap = res["captures"][str(c["capture_id"])]
                self.assertEqual((cap["width"], cap["height"], cap["grid"]["pitch"]), (SIZE, SIZE, 53))

    def test_different_colors_and_tier_marks_are_not_grouped(self):
        """오른쪽 아래(등급 표시 자리)가 다르면 같은 아이콘이어도 따로 묶는다. 왼쪽 위(개수 숫자)는 빼고 본다."""
        a = unknown_cells._vector(bytes(range(256)) * 2)[0]
        self.assertEqual(unknown_cells.distance(a, a), 0.0)
        self.add_batch([({(0, 0): GOLD, (0, 1): (200, 150, 40)}, [cell(0, 0), cell(0, 1)])])
        res = self.unknown()
        sizes = sorted(g["size"] for g in res["groups"])
        self.assertIn(2, sizes, "거의 같은 색(채널 하나가 10 다름)은 묶인다")
        self.add_batch([({(0, 0): GOLD, (0, 1): BLUE}, [cell(0, 0), cell(0, 1)]),
                        ({(0, 0): (GOLD, "tier"), (0, 1): (GOLD, "digit")}, [cell(0, 0), cell(0, 1)])])
        res = self.unknown()
        # 금색 4칸(개수 숫자가 있는 칸 포함), 파랑 1, 등급 표시가 있는 금색 1, Base의 밝은 칸 1
        self.assertEqual(sorted(g["size"] for g in res["groups"]), [1, 1, 1, 4])

    def test_count_unknown_cells_are_grouped_by_item(self):
        self.add_batch([
            ({(0, 0): GOLD, (0, 1): BLUE}, [cell(0, 0, "chaos", None), cell(0, 1, "exalted", None)]),
            ({(0, 0): GOLD}, [cell(0, 0, "chaos", None)]),
        ])
        res = self.unknown()
        chaos = next(g for g in res["groups"] if g["kind"] == "count" and g["item_id"] == "chaos")
        self.assertEqual((chaos["size"], chaos["name"], chaos["category"]), (2, "chaos", "Currency"))

    def test_open_batch_cells_are_counted_but_not_listed(self):
        analyze(self.store, [cell(0, 0), cell(1, 1)])          # Base의 열린 묶음 2의 캡처를 분석
        res = self.unknown()
        self.assertEqual((res["locked"], res["locked_batches"]), (2, [2]))
        self.assertEqual(res["cells"], 1)                       # 닫힌 묶음 1의 한 칸만

    def test_missing_image_makes_single_groups(self):
        self.add_batch([({(0, 0): GOLD, (0, 1): GOLD}, [cell(0, 0), cell(0, 1)])])
        for name in os.listdir(self.world.image_dir):
            os.remove(os.path.join(self.world.image_dir, name))
        res = self.unknown()
        self.assertEqual(sorted(g["size"] for g in res["groups"]), [1, 1, 1])
        self.assertTrue(all(not g["image"] for g in res["groups"]))
        self.assertEqual(res["no_image"], 3)

    def test_other_league_and_no_league(self):
        self.add_batch([({(0, 0): GOLD}, [cell(0, 0)])])
        self.assertEqual(self.unknown("Hardcore")["cells"], 0)
        self.store.db.execute("UPDATE batches SET league=NULL WHERE id=1")
        self.assertEqual(self.unknown("")["cells"], 1)

    def test_signature_cache_is_used(self):
        self.add_batch([({(0, 0): GOLD, (0, 1): GOLD}, [cell(0, 0), cell(0, 1)])])
        first = self.unknown(persist=True)
        stored = self.store.db.execute("SELECT COUNT(*) FROM cell_sigs").fetchone()[0]
        self.assertEqual(stored, 3)
        for name in os.listdir(self.world.image_dir):           # 그림이 없어도 캐시로 같게 묶는다
            os.remove(os.path.join(self.world.image_dir, name))
        self.assertEqual(self.ids(self.unknown()), self.ids(first))
        # 같은 귀환에서 다시 찍으면(taken_at이 바뀜) 캐시를 쓰지 않는다
        self.store.db.execute("UPDATE captures SET taken_at='2026-12-09 23:59:59'")
        self.assertEqual(sorted(g["size"] for g in self.unknown()["groups"]), [1, 1, 1])


class BulkEdits(UnknownBase):
    def setUp(self):
        super().setUp()
        self.add_batch([
            ({(0, 0): GOLD, (0, 1): GOLD, (1, 0): BLUE}, [cell(0, 0, count=2), cell(0, 1, count=None), cell(1, 0)]),
            ({(0, 0): GOLD}, [cell(0, 0, count=5)]),
        ])
        self.gold = self.unknown()["groups"][0]
        self.assertEqual(self.gold["size"], 3)
        self.gold_ids = [c["id"] for c in self.gold["cells"]]

    def counted(self):
        """금색 묶음의 칸 중 아이템을 정한 것 {(아이템, 개수)}."""
        marks = ",".join("?" * len(self.gold_ids))
        return set(self.store.db.execute(
            f"SELECT item_id, count FROM rewards WHERE item_id IS NOT NULL AND id IN ({marks})", self.gold_ids))

    def test_item_for_a_group_and_undo(self):
        with self.assertRaises(EditError) as err:               # 개수를 읽지 못한 칸이 있으면 개수를 넣으라고
            self.ed.rewards_item(self.gold_ids, "Currency", "divine")
        self.assertIn("1개", str(err.exception))
        picked = [i for i in self.gold_ids if i != self.gold["cells"][1]["id"]]     # 개수 모르는 칸을 뺐다
        res = self.ed.rewards_item(picked, "Currency", "divine")
        self.assertEqual((res["changed"], res["batches"]), (2, [3]))
        self.assertEqual(self.counted(), {("divine", 2), ("divine", 5)})
        self.assertEqual(self.unknown()["cells"], 3)                # 7칸 중 정한 2칸 빠짐(Base 1 + 이 묶음 4 = 5, -2)
        rows = report.collect(self.store.db, self.basis)["Standard"]
        self.assertEqual(sum(r.unknown for r in rows), 3)           # 통계의 모름 칸 수도
        log = self.ed.list_edits()[0]
        self.assertEqual((log["op"], log["summary"]), ("rewards.item", "알아보지 못한 칸 2개 → 디바인 오브 (묶음 1개)"))
        self.ed.undo(res["edit"])
        self.assertEqual(self.counted(), set())
        self.assertEqual(self.unknown()["cells"], 5)
        source = {s for (s,) in self.store.db.execute("SELECT source FROM rewards")}
        self.assertEqual(source, {None})

    def test_item_with_one_count_for_all(self):
        res = self.ed.rewards_item(self.gold_ids, "Currency", "chaos", count=1)
        self.assertEqual(res["changed"], 3)
        self.assertEqual(self.counted(), {("chaos", 1)})
        self.assertIn("1개씩", self.ed.list_edits()[0]["summary"])

    def test_not_a_reward_deletes_and_is_kept_on_reanalysis(self):
        res = self.ed.rewards_delete(self.gold_ids)
        self.assertEqual(res["changed"], 3)
        self.assertEqual(self.unknown()["cells"], 2)
        # 다시 분석해도 지운 칸은 채우지 않는다(손 편집이 우선)
        analyze(self.store, [cell(0, 0), cell(0, 1), cell(1, 0)], only_new=False)
        left = {(w, r, c) for w, r, c in self.store.db.execute(
            "SELECT capture_id, row, col FROM rewards WHERE item_id IS NULL")}
        gone = {(w, r, c) for w, r, c in self.store.db.execute(
            "SELECT json_extract(data, '$.capture_id'), json_extract(data, '$.row'), json_extract(data, '$.col')"
            " FROM trash WHERE kind='rewards'")}
        self.assertEqual(len(gone), 3)
        self.assertFalse(left & gone)
        self.ed.undo(res["edit"])
        self.assertEqual(len(self.store.db.execute("SELECT * FROM trash").fetchall()), 0)

    def test_count_per_cell(self):
        blind = self.gold["cells"][1]["id"]
        self.store.db.execute("UPDATE rewards SET item_id='chaos', category='Currency', name='카오스 오브' WHERE id=?",
                              (blind,))
        res = self.ed.rewards_count([[blind, 4]])
        self.assertEqual(res["changed"], 1)
        self.assertEqual(self.store.db.execute("SELECT count, source FROM rewards WHERE id=?", (blind,)).fetchone(),
                         (4, "edited"))
        self.ed.undo(res["edit"])
        self.assertEqual(self.store.db.execute("SELECT count, source FROM rewards WHERE id=?", (blind,)).fetchone(),
                         (None, None))

    def test_refusals(self):
        with self.assertRaises(EditError):
            self.ed.rewards_item([], "Currency", "chaos")
        with self.assertRaises(EditError):
            self.ed.rewards_item(self.gold_ids, "Currency", "gold-coin", count=1)     # 시세 항목에 없는 것
        with self.assertRaises(EditError):
            self.ed.rewards_delete(list(range(1, MAX_BULK + 2)))
        with self.assertRaises(EditError):
            self.ed.rewards_delete(self.gold_ids + [999999])        # 없는 줄이 섞이면 아무것도 바꾸지 않는다
        base = self.open_new()                                      # 기록 중인 묶음의 칸
        cid = self.play(base, 0, {(0, 0): GOLD}, [cell(0, 0)])
        open_id = self.store.db.execute("SELECT id FROM rewards WHERE capture_id=?", (cid,)).fetchone()[0]
        with self.assertRaises(EditError) as err:
            self.ed.rewards_delete(self.gold_ids + [open_id])
        self.assertIn("진행 중", str(err.exception))
        self.assertEqual(self.unknown()["cells"], 5)                # 하나도 바뀌지 않았다
        with self.assertRaises(EditError):
            self.ed.rewards_count([[self.gold_ids[0], 0]])

    def test_undo_refused_after_later_change(self):
        res = self.ed.rewards_item(self.gold_ids, "Currency", "chaos", count=1)
        later = self.ed.reward_count(self.gold_ids[0], 9)
        with self.assertRaises(EditError):
            self.ed.undo(res["edit"])
        self.ed.undo(later["edit"])
        self.ed.undo(res["edit"])
        self.assertEqual(self.counted(), set())
        deleted = self.ed.rewards_delete(self.gold_ids[:1])
        res = self.ed.rewards_item(self.gold_ids[1:], "Currency", "chaos", count=1)
        self.ed.undo(deleted["edit"])
        self.ed.undo(res["edit"])
        self.assertEqual(self.unknown()["cells"], 5)


class StaticFile(UnknownBase):
    def test_write_site_writes_unknown_js_and_cache(self):
        self.add_batch([({(0, 0): GOLD, (0, 1): GOLD}, [cell(0, 0), cell(0, 1)])])
        out = os.path.join(self.tmp, "stats")
        webdata.write_site(out, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web"),
                           webdata.Builder(self.store.db, self.basis, "Standard", 0.0, self.world.image_dir,
                                           webdata.url_path(self.world.image_dir, out)), "2026-12-11 10:00:00")
        with open(os.path.join(out, "unknown.js"), encoding="utf-8") as f:
            text = f.read()
        data = json.loads(text[text.index("= ") + 2:].strip().rstrip(";"))
        res = data["leagues"]["Standard"]
        self.assertEqual((data["generated_at"], res["cells"]), ("2026-12-11 10:00:00", 3))
        cap = next(iter(res["captures"].values()))
        self.assertTrue(cap["image_url"].startswith("../captures/"))
        self.assertGreater(self.store.db.execute("SELECT COUNT(*) FROM cell_sigs").fetchone()[0], 0)
        self.assertIn("unknown-view.js", os.listdir(out))
        self.assertNotIn("://", text)                               # 바깥 주소 없음(이미지는 상대 주소)


class Server(ServerBase, UnknownBase):
    """편집 서버의 GET /api/unknown과 POST /api/edit의 rewards.*(임시 포트, 시험마다 끈다)."""

    def prepare(self):
        self.add_batch([({(0, 0): GOLD, (0, 1): GOLD, (1, 0): BLUE}, [cell(0, 0), cell(0, 1), cell(1, 0)])])

    def test_unknown_view_and_bulk_edit_through_the_server(self):
        status, res = self.get("/api/unknown?league=Standard")
        self.assertEqual(status, 200)
        self.assertEqual((res["cells"], res["generated_at"]), (4, "2026-12-10 10:00:00"))
        gold = res["groups"][0]
        self.assertEqual(gold["size"], 2)
        cap = res["captures"][str(gold["cells"][0]["capture_id"])]
        self.assertEqual(cap["image_url"], f"/api/captures/{gold['cells'][0]['capture_id']}/image")
        self.assertEqual(self.get("/api/unknown")[1]["league"], "Standard")         # 리그를 빼면 지금 리그
        cached = self.server.site._unknown["Standard"]
        self.get("/api/unknown?league=Standard")
        self.assertIs(self.server.site._unknown["Standard"], cached)               # 편집이 없으면 다시 만들지 않는다
        # GET은 아무것도 쓰지 않는다: 서명 캐시 표도 만들지 않는다(stats가 화면을 만들 때만 쓴다)
        self.assertIsNone(self.db.execute("SELECT 1 FROM sqlite_master WHERE name='cell_sigs'").fetchone())

        ids = [c["id"] for c in gold["cells"]]
        status, out = self.edit({"op": "rewards.delete", "rewards": ids}, token=False)
        self.assertEqual(status, 403)                                               # 쓰기 검사는 다른 편집과 같다
        status, out = self.edit({"op": "rewards.item", "rewards": ids, "category": "Currency", "item_id": "chaos",
                                 "count": None})
        self.assertEqual(status, 200, out)
        self.assertEqual(out["changed"], 2)
        after = self.get("/api/unknown?league=Standard")[1]
        self.assertEqual(after["cells"], 2)
        self.assertEqual(self.get("/api/batches?league=Standard")[1]["batches"][-1]["unknown_cells"], 1)
        status, out = self.edit({"op": "undo", "edit": out["edit"]})
        self.assertEqual(status, 200, out)
        self.assertEqual(self.get("/api/unknown?league=Standard")[1]["cells"], 4)
        status, out = self.edit({"op": "rewards.count", "counts": [[ids[0], "x"]]})
        self.assertEqual(status, 409)
        status, out = self.edit({"op": "rewards.delete", "rewards": "1,2"})
        self.assertEqual(status, 409)
